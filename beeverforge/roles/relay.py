"""THE PROGRAM A HARNESS STARTS AS ITS TOOL SERVER: it carries bytes, and holds nothing (ADR-0061).

A harness starts its tool server itself, as a child, over standard input and output. Were that child
the factory, it would need the factory's credentials in an environment the model's own process
shares, and it would pay the platform's whole start for every message. So the child is this: it
connects to the socket the platform opened for the turn, and copies bytes both ways until either end
closes. Who is speaking, what may be done and every credential stay on the other side.

THE STANDARD LIBRARY ONLY, AND NO IMPORT OF THIS PACKAGE: it is started as a file, by path, with
`python -I -S`, so it is up in milliseconds and reads nothing from its environment.
"""

import os
import socket
import sys
import threading


def main(path: str) -> int:
    wire = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    wire.connect(path)

    def up() -> None:
        try:
            while chunk := os.read(0, 65536):
                wire.sendall(chunk)
            wire.shutdown(socket.SHUT_WR)
        except OSError:
            pass    # the platform closed its end: the turn is over, and the copy down ends with it

    threading.Thread(target=up, daemon=True).start()
    try:
        while chunk := wire.recv(65536):
            rest = memoryview(chunk)
            while rest:
                rest = rest[os.write(1, rest):]
    except OSError:
        pass        # the harness went away: there is nobody left to carry to
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
