import socket
import struct
import sys
from getpass import getpass
from evdev import InputDevice, list_devices, ecodes

TARGET_PORT       = 5555
HANDSHAKE_TIMEOUT = 5.0

ABS_AXES     = {0, 1, 2, 3, 4, 5, 16, 17}
HAT_AXES     = {16, 17}
PS4_KEYWORDS = {"sony", "playstation", "dualshock", "ps4", "wireless controller"}


def normalize(raw: int, min_val: int, max_val: int) -> int:
    if max_val == min_val:
        return 0
    ratio = (raw - min_val) / (max_val - min_val)
    return int(ratio * 65534) - 32767


class PS4Bridge:
    def __init__(self, ip: str, port: int, password: str = "") -> None:
        self.ip        = ip
        self.port      = port
        self.password  = password
        self.sock      = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.device    = None
        self.axis_info: dict[int, tuple[int, int]] = {}

    def _handshake(self) -> bool:
        self.sock.settimeout(HANDSHAKE_TIMEOUT)
        try:
            self.sock.sendto(f"PS4:HELLO:{self.password}".encode(), (self.ip, self.port))
            data, _ = self.sock.recvfrom(64)

            if data == b"PS4:ACK":
                return True
            if data == b"PS4:REJECT":
                print("  Access denied.")
            return False
        except socket.timeout:
            print("  Connection timed out.")
            return False
        finally:
            self.sock.settimeout(None)

    def _detect_controller(self) -> str | None:
        candidates = []

        for path in list_devices():
            try:
                dev = InputDevice(path)
                if any(k in dev.name.lower() for k in PS4_KEYWORDS):
                    candidates.append((path, dev.name))
            except Exception:
                pass

        if not candidates:
            print("  No PS4 controller found.")
            return None

        if len(candidates) == 1:
            path, name = candidates[0]
            print(f"  Controller: {name}")
            return path

        print("  Multiple controllers found:\n")
        for i, (path, name) in enumerate(candidates, 1):
            print(f"    {i}.  {name}  ({path})")

        try:
            choice = int(input("\n  Select (number): ")) - 1
            return candidates[choice][0]
        except (ValueError, IndexError):
            print("  Invalid selection.")
            return None

    def _load_axis_ranges(self) -> None:
        for code, absinfo in self.device.capabilities().get(ecodes.EV_ABS, []):
            if code in ABS_AXES:
                self.axis_info[code] = (absinfo.min, absinfo.max)

    def run(self) -> None:
        path = self._detect_controller()
        if not path:
            sys.exit(1)

        try:
            self.device = InputDevice(path)
        except PermissionError:
            print("  Permission denied. Add your user to the 'input' group:")
            print("    sudo usermod -aG input $USER")
            sys.exit(1)

        self._load_axis_ranges()

        print(f"  Connecting to {self.ip}:{self.port}...")
        if not self._handshake():
            sys.exit(1)

        print("  Connected.\n")

        try:
            for event in self.device.read_loop():
                if event.type not in (0, 1, 3):
                    continue

                value = event.value

                if event.type == 3 and event.code in ABS_AXES and event.code not in HAT_AXES:
                    if event.code in self.axis_info:
                        min_v, max_v = self.axis_info[event.code]
                        value = normalize(event.value, min_v, max_v)

                try:
                    packet = struct.pack("!HHi", event.type, event.code, value)
                    self.sock.sendto(packet, (self.ip, self.port))
                except OSError:
                    pass

        except KeyboardInterrupt:
            print("\n  Stopped.\n")
        finally:
            self.sock.close()


def main() -> None:
    target_ip = input("  Target IP: ").strip()
    password  = getpass("  Password (blank if none): ")
    print()
    PS4Bridge(target_ip, TARGET_PORT, password).run()


if __name__ == "__main__":
    main()
