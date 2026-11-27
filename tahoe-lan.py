"""Forward one QEMU IPv4 guest to one selected Windows physical NIC."""
import argparse
import ctypes as ct
import os
import socket
import struct
import time

ETH_IPV4 = b"\x08\x00"
ETH_ARP = b"\x08\x06"
BROADCAST = b"\xff" * 6


class Filter(ct.Structure):
    _fields_ = [("length", ct.c_uint), ("instructions", ct.c_void_p)]


class PacketHeader(ct.Structure):
    _fields_ = [
        ("seconds", ct.c_long), ("microseconds", ct.c_long),
        ("captured", ct.c_uint), ("length", ct.c_uint),
    ]


class Capture:
    def __init__(self, guid, wireless):
        path = os.path.join(os.environ["SystemRoot"], "System32", "Npcap")
        self.dll_directory = os.add_dll_directory(path)
        pcap = ct.CDLL(os.path.join(path, "wpcap.dll"))
        pointer, integer, string = ct.c_void_p, ct.c_int, ct.c_char_p

        def bind(name, result, *arguments):
            fn = getattr(pcap, "pcap_" + name)
            fn.restype, fn.argtypes = result, arguments
            return fn

        open_live = bind("open_live", pointer, string, integer, integer, integer, pointer)
        self.close_handle = bind("close", None, pointer)
        self.error = bind("geterr", string, pointer)
        self.compile = bind("compile", integer, pointer, ct.POINTER(Filter), string, integer, ct.c_uint)
        self.set_filter = bind("setfilter", integer, pointer, ct.POINTER(Filter))
        self.free_filter = bind("freecode", None, ct.POINTER(Filter))
        self.send_packet = bind("sendpacket", integer, pointer, string, integer)
        self.next_packet = bind("next_ex", integer, pointer, ct.POINTER(ct.POINTER(PacketHeader)), ct.POINTER(pointer))
        nonblock = bind("setnonblock", integer, pointer, integer, pointer)
        datalink = bind("datalink", integer, pointer)
        error = ct.create_string_buffer(256)
        name = r"\Device\NPF_{" + guid.strip("{}") + "}"
        self.handle = open_live(name.encode(), 65535, int(not wireless), 10, error)
        if not self.handle:
            raise OSError(error.value.decode(errors="replace"))
        try:
            if datalink(self.handle) != 1:
                raise OSError("Npcap adapter does not expose Ethernet frames")
            self.check(nonblock(self.handle, 1, error))
        except Exception:
            self.close()
            raise

    def check(self, status):
        if status:
            raise OSError(self.error(self.handle).decode(errors="replace"))

    def restrict(self, expression):
        compiled = Filter()
        self.check(self.compile(self.handle, ct.byref(compiled), expression.encode(), 1, 0xffffffff))
        try:
            self.check(self.set_filter(self.handle, ct.byref(compiled)))
        finally:
            self.free_filter(ct.byref(compiled))

    def receive(self):
        header, data = ct.POINTER(PacketHeader)(), ct.c_void_p()
        status = self.next_packet(self.handle, ct.byref(header), ct.byref(data))
        if status < 0:
            self.check(status)
        if status:
            return ct.string_at(data, header.contents.captured)
        return None

    def send(self, frame):
        self.check(self.send_packet(self.handle, frame, len(frame)))

    def close(self):
        self.close_handle(self.handle)
        self.dll_directory.close()


def bootp_offset(frame, ports):
    if len(frame) < 282 or frame[12:14] != ETH_IPV4 or frame[23] != 17:
        return None
    udp = 14 + (frame[14] & 15) * 4
    if len(frame) >= udp + 248 and struct.unpack_from("!HH", frame, udp) == ports:
        return udp + 8
    return None


def dhcp_type(frame, offset):
    if frame[offset + 236:offset + 240] != bytes.fromhex("63825363"):
        return None
    index = offset + 240
    while index < len(frame):
        kind = frame[index]
        index += 1
        if kind == 255:
            break
        if kind == 0:
            continue
        if index >= len(frame):
            break
        size = frame[index]
        index += 1
        if kind == 53 and size == 1 and index < len(frame):
            return frame[index]
        index += size
    return None


class Relay:
    def __init__(self, capture, guest, host, wireless):
        self.capture = capture
        self.guest = guest
        self.host = host
        self.wire_mac = host if wireless else guest
        self.wireless = wireless
        self.transaction = None
        self.address = None
        self.restrict()

    def restrict(self):
        destination = self.wire_mac.hex(":")
        rules = ["udp and src port 67 and dst port 68"]
        if self.address:
            ip = socket.inet_ntoa(self.address)
            rules.extend([
                f"ip and dst host {ip} and ether dst {destination}",
                f"arp and arp[24:4] = 0x{self.address.hex()}",
            ])
        self.capture.restrict(" or ".join(f"({rule})" for rule in rules))

    def outbound(self, frame):
        if len(frame) < 14 or frame[6:12] != self.guest:
            return
        if frame[12:14] == ETH_IPV4 and len(frame) >= 34:
            offset = bootp_offset(frame, (68, 67))
            if offset is not None and frame[offset + 28:offset + 34] == self.guest:
                self.transaction = frame[offset + 4:offset + 8]
                if self.wireless and frame[26:30] == bytes(4):
                    # Wi-Fi cannot receive an initial unicast reply to the guest MAC.
                    # IPv4 permits a zero UDP checksum after changing the DHCP flag.
                    frame = (frame[:offset - 2] + bytes(2)
                             + frame[offset:offset + 10] + bytes([frame[offset + 10] | 0x80])
                             + frame[offset + 11:])
            elif not self.address or frame[26:30] != self.address:
                return
        elif frame[12:14] == ETH_ARP and len(frame) >= 42:
            if not self.address or frame[28:32] not in (bytes(4), self.address):
                return
            if self.wireless:
                frame = frame[:22] + self.host + frame[28:]
        else:
            return
        self.capture.send(frame[:6] + self.wire_mac + frame[12:])

    def inbound(self, frame):
        offset = bootp_offset(frame, (67, 68))
        if offset is not None:
            if (frame[offset + 28:offset + 34] != self.guest
                    or frame[offset + 4:offset + 8] != self.transaction):
                return None
            kind = dhcp_type(frame, offset)
            address = frame[offset + 16:offset + 20]
            if kind == 5 and address != bytes(4) and address != self.address:
                self.address = address
                self.restrict()
                print("DHCP ACK", socket.inet_ntoa(self.address), flush=True)
            elif kind == 6 and self.address:
                self.address = None
                self.restrict()
        elif not self.address or frame[6:12] == self.wire_mac:
            return None
        elif frame[12:14] == ETH_ARP and len(frame) >= 42 and frame[38:42] == self.address:
            if self.wireless and frame[32:38] == self.host:
                frame = frame[:32] + self.guest + frame[38:]
        elif frame[12:14] != ETH_IPV4 or frame[30:34] != self.address:
            return None
        if frame[:6] in (self.wire_mac, self.guest):
            return self.guest + frame[6:]
        if frame[:6] == BROADCAST:
            return frame
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guid", required=True)
    parser.add_argument("--host-mac", required=True)
    parser.add_argument("--guest-mac", required=True)
    parser.add_argument("--wireless", action="store_true")
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--qemu", type=int, required=True)
    args = parser.parse_args()
    guest = bytes.fromhex(args.guest_mac.replace(":", "").replace("-", ""))
    host = bytes.fromhex(args.host_mac.replace(":", "").replace("-", ""))
    if len(host) != 6 or len(guest) != 6 or guest == host:
        parser.error("expected distinct Ethernet MAC addresses")

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as local:
        local.bind(("127.0.0.1", args.listen))
        local.connect(("127.0.0.1", args.qemu))
        local.setblocking(False)
        capture = Capture(args.guid, args.wireless)
        try:
            relay = Relay(capture, guest, host, args.wireless)
            print("READY", flush=True)
            while True:
                active = False
                for _ in range(32):
                    try:
                        frame = local.recv(65535)
                    except (BlockingIOError, ConnectionResetError):
                        break
                    relay.outbound(frame)
                    active = True
                for _ in range(32):
                    frame = capture.receive()
                    if frame is None:
                        break
                    active = True
                    forwarded = relay.inbound(frame)
                    if forwarded:
                        try:
                            local.send(forwarded)
                        except ConnectionResetError:
                            pass
                if not active:
                    time.sleep(0.001)
        finally:
            capture.close()


if __name__ == "__main__":
    main()
