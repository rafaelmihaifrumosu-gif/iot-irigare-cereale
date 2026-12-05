"""Broker MQTT 3.1.1 local in Python pur (alternativa rapida la Mosquitto pentru testare LAN)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import threading
from dataclasses import dataclass, field

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%H:%M:%S")
LOG = logging.getLogger("mqtt-broker")


def topic_matches(topic_filter: str, topic_name: str) -> bool:
    """Verifica potrivirea unui topic MQTT cu wildcard-urile '+' si '#' conform MQTT 3.1.1."""
    if topic_filter == "#":
        return True

    filter_parts = topic_filter.split("/")
    topic_parts = topic_name.split("/")

    for idx, f_part in enumerate(filter_parts):
        if f_part == "#":
            return idx == len(filter_parts) - 1
        if idx >= len(topic_parts):
            return False
        if f_part != "+" and f_part != topic_parts[idx]:
            return False

    return len(filter_parts) == len(topic_parts)


def encode_remaining_length(length: int) -> bytes:
    """Codifica lungimea ramasa conform specificatiei MQTT 3.1.1."""
    out = bytearray()
    while True:
        encoded_byte = length % 128
        length //= 128
        if length > 0:
            encoded_byte |= 0x80
        out.append(encoded_byte)
        if length == 0:
            break
    return bytes(out)


async def read_remaining_length(reader: asyncio.StreamReader) -> int:
    """Citeste lungimea ramasa dintr-un flux TCP MQTT."""
    multiplier = 1
    value = 0
    for _ in range(4):
        byte_data = await reader.readexactly(1)
        encoded_byte = byte_data[0]
        value += (encoded_byte & 0x7F) * multiplier
        if (encoded_byte & 0x80) == 0:
            return value
        multiplier *= 128
    raise ValueError("Lungime ramasa MQTT invalida")


def build_publish_packet(topic: str, payload: bytes) -> bytes:
    """Construieste un pachet MQTT PUBLISH cu QoS 0."""
    topic_bytes = topic.encode("utf-8")
    body = len(topic_bytes).to_bytes(2, "big") + topic_bytes + payload
    return b"\x30" + encode_remaining_length(len(body)) + body


@dataclass
class ClientSession:
    """Reprezinta un client conectat la broker."""

    writer: asyncio.StreamWriter
    address: str
    client_id: str = "necunoscut"
    subscriptions: set[str] = field(default_factory=set)


class LocalMqttBroker:
    """Server asyncio minimalist compatibil cu paho-mqtt (CONNECT, PUBLISH, SUBSCRIBE, PING)."""

    def __init__(self, host: str = "0.0.0.0", port: int = 1883) -> None:
        self.host = host
        self.port = port
        self.sessions: dict[asyncio.StreamWriter, ClientSession] = {}
        self.server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        """Porneste serverul TCP si asculta conexiuni MQTT."""
        self.server = await asyncio.start_server(self._handle_client, self.host, self.port)
        LOG.info("Broker MQTT local pornit pe %s:%d (Ctrl+C pentru oprire)", self.host, self.port)

    async def serve_forever(self) -> None:
        """Ruleaza bucla principala a brokerului."""
        await self.start()
        assert self.server is not None
        async with self.server:
            await self.server.serve_forever()

    async def stop(self) -> None:
        """Opreste serverul si inchide conexiunile active."""
        for writer in list(self.sessions):
            writer.close()
        self.sessions.clear()
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        addr = f"{peer[0]}:{peer[1]}" if peer else "local"
        session = ClientSession(writer=writer, address=addr)
        self.sessions[writer] = session

        try:
            while True:
                first = await reader.readexactly(1)
                header_byte = first[0]
                packet_type = header_byte >> 4
                flags = header_byte & 0x0F
                rem_len = await read_remaining_length(reader)
                body = await reader.readexactly(rem_len) if rem_len > 0 else b""

                if packet_type == 1:  # CONNECT
                    session.client_id = self._parse_connect_client_id(body) or addr
                    writer.write(b"\x20\x02\x00\x00")  # CONNACK
                    await writer.drain()
                    LOG.info("Conectat: %s (%s)", session.client_id, addr)

                elif packet_type == 3:  # PUBLISH
                    qos = (flags >> 1) & 0x03
                    topic, payload, packet_id = self._parse_publish(body, qos)
                    if qos == 1 and packet_id is not None:
                        writer.write(b"\x40\x02" + packet_id.to_bytes(2, "big"))  # PUBACK
                        await writer.drain()
                    await self._fanout_publish(session, topic, payload)

                elif packet_type == 8:  # SUBSCRIBE
                    packet_id, topics = self._parse_subscribe(body)
                    for topic_filter in topics:
                        session.subscriptions.add(topic_filter)
                        LOG.info("Abonare [%s] -> %s", session.client_id, topic_filter)
                    granted = bytes([0] * len(topics))
                    suback_body = packet_id.to_bytes(2, "big") + granted
                    writer.write(b"\x90" + encode_remaining_length(len(suback_body)) + suback_body)
                    await writer.drain()

                elif packet_type == 10:  # UNSUBSCRIBE
                    packet_id, topics = self._parse_unsubscribe(body)
                    for topic_filter in topics:
                        session.subscriptions.discard(topic_filter)
                    writer.write(b"\xb0\x02" + packet_id.to_bytes(2, "big"))
                    await writer.drain()

                elif packet_type == 12:  # PINGREQ
                    writer.write(b"\xd0\x00")
                    await writer.drain()

                elif packet_type == 14:  # DISCONNECT
                    break

        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            self.sessions.pop(writer, None)
            if not writer.is_closing():
                writer.close()
            LOG.info("Deconectat: %s (%s)", session.client_id, addr)

    async def _fanout_publish(self, publisher: ClientSession, topic: str, payload: bytes) -> None:
        packet = build_publish_packet(topic, payload)
        deliveries = 0
        for other_writer, other_session in list(self.sessions.items()):
            if any(topic_matches(sub, topic) for sub in other_session.subscriptions):
                try:
                    other_writer.write(packet)
                    await other_writer.drain()
                    deliveries += 1
                except ConnectionError:
                    pass
        LOG.info("PUBLISH [%s] -> %s (%dB, livrat la %d sub)", publisher.client_id, topic, len(payload), deliveries)

    @staticmethod
    def _parse_connect_client_id(body: bytes) -> str:
        if len(body) < 4:
            return ""
        proto_len = int.from_bytes(body[0:2], "big")
        pos = 2 + proto_len + 4  # protocol level (1) + flags (1) + keepalive (2)
        if pos + 2 > len(body):
            return ""
        cid_len = int.from_bytes(body[pos : pos + 2], "big")
        pos += 2
        return body[pos : pos + cid_len].decode("utf-8", errors="replace")

    @staticmethod
    def _parse_publish(body: bytes, qos: int) -> tuple[str, bytes, int | None]:
        topic_len = int.from_bytes(body[0:2], "big")
        pos = 2
        topic = body[pos : pos + topic_len].decode("utf-8", errors="replace")
        pos += topic_len
        packet_id = None
        if qos > 0:
            packet_id = int.from_bytes(body[pos : pos + 2], "big")
            pos += 2
        return topic, body[pos:], packet_id

    @staticmethod
    def _parse_subscribe(body: bytes) -> tuple[int, list[str]]:
        packet_id = int.from_bytes(body[0:2], "big")
        pos = 2
        topics: list[str] = []
        while pos + 2 <= len(body):
            t_len = int.from_bytes(body[pos : pos + 2], "big")
            pos += 2
            topics.append(body[pos : pos + t_len].decode("utf-8", errors="replace"))
            pos += t_len + 1  # +1 octet QoS cerut
        return packet_id, topics

    @staticmethod
    def _parse_unsubscribe(body: bytes) -> tuple[int, list[str]]:
        packet_id = int.from_bytes(body[0:2], "big")
        pos = 2
        topics: list[str] = []
        while pos + 2 <= len(body):
            t_len = int.from_bytes(body[pos : pos + 2], "big")
            pos += 2
            topics.append(body[pos : pos + t_len].decode("utf-8", errors="replace"))
            pos += t_len
        return packet_id, topics


def get_local_lan_ip() -> str:
    """Detecteaza adresa IP locala din LAN pentru conectarea celorlalte laptopuri."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.3)
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def is_broker_listening(port: int, host: str = "127.0.0.1") -> bool:
    """Verifica rapid daca un broker MQTT asculta deja pe portul specificat."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


class EmbeddedBrokerRunner:
    """Ruleaza LocalMqttBroker intr-un thread separat pentru integrare directa in aplicatiile GUI."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._broker: LocalMqttBroker | None = None
        self.running_port: int | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._broker is not None

    def start(self, port: int = 1883, host: str = "0.0.0.0") -> tuple[str, str]:
        """Porneste brokerul local; returneaza ('started'|'existing'|'error', mesaj)."""
        if self.is_running and self.running_port == port:
            return "started", f"Broker gazduit activ pe {get_local_lan_ip()}:{port}"

        if self.is_running:
            self.stop()

        if is_broker_listening(port):
            return "existing", f"Exista deja un broker pe portul {port}; ma conectez la el"

        ready = threading.Event()
        err_holder: list[str] = []
        loop = asyncio.new_event_loop()
        broker = LocalMqttBroker(host=host, port=port)

        def _worker() -> None:
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(broker.start())
                ready.set()
                loop.run_forever()
            except OSError as exc:
                err_holder.append(str(exc))
                ready.set()
            finally:
                try:
                    loop.run_until_complete(broker.stop())
                except Exception:
                    pass
                loop.close()

        thread = threading.Thread(target=_worker, name=f"embedded-mqtt-{port}", daemon=True)
        thread.start()
        ready.wait(timeout=3.0)

        if err_holder:
            return "error", f"Nu am putut porni brokerul pe :{port} ({err_holder[0]})"

        self._loop = loop
        self._thread = thread
        self._broker = broker
        self.running_port = port
        return "started", f"Broker gazduit pe {get_local_lan_ip()}:{port} (LAN)"

    def stop(self) -> None:
        """Opreste curat brokerul integrat daca a fost pornit de aceasta aplicatie."""
        if self._loop is not None and self._thread is not None and self._thread.is_alive():
            if self._broker is not None:
                try:
                    asyncio.run_coroutine_threadsafe(self._broker.stop(), self._loop).result(timeout=2.0)
                except Exception:
                    pass
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except Exception:
                pass
            self._thread.join(timeout=2.0)
        self._loop = None
        self._thread = None
        self._broker = None
        self.running_port = None


def main() -> None:
    parser = argparse.ArgumentParser(description="Broker MQTT local pentru proiectul de irigare")
    parser.add_argument("--host", default="0.0.0.0", help="Adresa IP de ascultare (implicit 0.0.0.0 pentru LAN)")
    parser.add_argument("--port", type=int, default=1883, help="Port TCP MQTT (implicit 1883)")
    args = parser.parse_args()

    broker = LocalMqttBroker(host=args.host, port=args.port)
    try:
        asyncio.run(broker.serve_forever())
    except KeyboardInterrupt:
        LOG.info("Broker oprit.")


if __name__ == "__main__":
    main()
