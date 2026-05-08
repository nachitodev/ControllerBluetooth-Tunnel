import argparse
import socket
import struct
import sys
import vgamepad as vg

PORT = 5555

BUTTON_MAP: dict[int, vg.DS4_BUTTONS] = {
    304: vg.DS4_BUTTONS.DS4_BUTTON_CROSS,
    305: vg.DS4_BUTTONS.DS4_BUTTON_CIRCLE,
    307: vg.DS4_BUTTONS.DS4_BUTTON_TRIANGLE,
    308: vg.DS4_BUTTONS.DS4_BUTTON_SQUARE,
    310: vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_LEFT,
    311: vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_RIGHT,
    312: vg.DS4_BUTTONS.DS4_BUTTON_TRIGGER_LEFT,
    313: vg.DS4_BUTTONS.DS4_BUTTON_TRIGGER_RIGHT,
    314: vg.DS4_BUTTONS.DS4_BUTTON_SHARE,
    315: vg.DS4_BUTTONS.DS4_BUTTON_OPTIONS,
    317: vg.DS4_BUTTONS.DS4_BUTTON_THUMB_LEFT,
    318: vg.DS4_BUTTONS.DS4_BUTTON_THUMB_RIGHT,
}

SPECIAL_BUTTON_MAP: dict[int, vg.DS4_SPECIAL_BUTTONS] = {
    316: vg.DS4_SPECIAL_BUTTONS.DS4_SPECIAL_BUTTON_PS,
    319: vg.DS4_SPECIAL_BUTTONS.DS4_SPECIAL_BUTTON_TOUCHPAD,
}

DPAD_TABLE: dict[tuple[int, int], vg.DS4_DPAD_DIRECTIONS] = {
    ( 0,  0): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NONE,
    ( 0, -1): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NORTH,
    ( 0,  1): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_SOUTH,
    (-1,  0): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_WEST,
    ( 1,  0): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_EAST,
    ( 1, -1): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NORTHEAST,
    ( 1,  1): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_SOUTHEAST,
    (-1, -1): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NORTHWEST,
    (-1,  1): vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_SOUTHWEST,
}

EV_KEY = 1
EV_ABS = 3


def _trigger_value(normalized: int) -> int:
    return int((normalized + 32767) / 65534 * 255)


def _clamp(value: int, lo: int = -32767, hi: int = 32767) -> int:
    return max(lo, min(hi, value))


def _resolve_dpad(hx: int, hy: int) -> vg.DS4_DPAD_DIRECTIONS:
    return DPAD_TABLE.get((hx, hy), vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NONE)


class PS4VirtualReceiver:
    def __init__(self, port: int, password: str | None = None) -> None:
        self.port     = port
        self.password = password
        self.gamepad  = vg.VDS4Gamepad()
        self.sock     = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.client: str | None = None
        self.lx = self.ly = 0
        self.rx = self.ry = 0
        self.hx = self.hy = 0

    def _authenticate(self, addr: tuple[str, int], payload: str) -> None:
        ip = addr[0]

        if self.password is not None and payload != self.password:
            self.sock.sendto(b"PS4:REJECT", addr)
            print(f"  Rejected: {ip}")
            return

        self.sock.sendto(b"PS4:ACK", addr)

        if self.client != ip:
            if self.client:
                print(f"  Disconnected: {self.client}")
            self.client = ip
            print(f"  Connected: {ip}")

    def _handle_control(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            message = data.decode()
        except UnicodeDecodeError:
            return

        if message.startswith("PS4:HELLO:"):
            self._authenticate(addr, message[len("PS4:HELLO:"):])

    def _process(self, etype: int, code: int, value: int) -> None:
        if etype == EV_KEY:
            if code in BUTTON_MAP:
                btn    = BUTTON_MAP[code]
                action = self.gamepad.press_button if value else self.gamepad.release_button
                action(button=btn)
                self.gamepad.update()

            elif code in SPECIAL_BUTTON_MAP:
                btn    = SPECIAL_BUTTON_MAP[code]
                action = self.gamepad.press_special_button if value else self.gamepad.release_special_button
                action(special_button=btn)
                self.gamepad.update()

        elif etype == EV_ABS:
            if code == 2:
                self.gamepad.left_trigger(value=_trigger_value(value))
            elif code == 5:
                self.gamepad.right_trigger(value=_trigger_value(value))
            elif code == 0:
                self.lx = _clamp(value)
                self.gamepad.left_joystick(x_value=self.lx, y_value=self.ly)
            elif code == 1:
                self.ly = _clamp(value)
                self.gamepad.left_joystick(x_value=self.lx, y_value=self.ly)
            elif code == 3:
                self.rx = _clamp(value)
                self.gamepad.right_joystick(x_value=self.rx, y_value=self.ry)
            elif code == 4:
                self.ry = _clamp(value)
                self.gamepad.right_joystick(x_value=self.rx, y_value=self.ry)
            elif code == 16:
                self.hx = value
                self.gamepad.directional_pad(direction=_resolve_dpad(self.hx, self.hy))
            elif code == 17:
                self.hy = value
                self.gamepad.directional_pad(direction=_resolve_dpad(self.hx, self.hy))

            self.gamepad.update()

    def run(self) -> None:
        try:
            self.sock.bind(("0.0.0.0", self.port))
        except OSError as e:
            print(f"  Failed to bind port {self.port}: {e}")
            sys.exit(1)

        mode = "password protected" if self.password else "open"
        print(f"  Listening on port {self.port}  [{mode}]")

        self.sock.settimeout(3)

        try:
            while True:
                try:
                    data, addr = self.sock.recvfrom(1024)
                except socket.timeout:
                    continue

                if data.startswith(b"PS4:"):
                    self._handle_control(data, addr)
                    continue

                if addr[0] != self.client:
                    continue

                if len(data) < 8:
                    continue

                etype, code, value = struct.unpack("!HHi", data[:8])

                try:
                    self._process(etype, code, value)
                except Exception:
                    pass

        except KeyboardInterrupt:
            print("\n  Stopped.\n")
        finally:
            self.sock.close()
            try:
                self.gamepad.reset()
                self.gamepad.update()
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="PS4 virtual controller receiver")
    parser.add_argument("--password", metavar="PASS", default=None, help="Require password from sender")
    args = parser.parse_args()

    PS4VirtualReceiver(PORT, args.password).run()


if __name__ == "__main__":
    main()
