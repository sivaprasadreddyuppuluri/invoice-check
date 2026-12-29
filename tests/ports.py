import os
import socket


def free_ports(count: int) -> list[int]:
    """Ports with a free neighbour, because n8n and Qdrant also use the next one."""
    found: list[int] = []
    first = 15600 + os.getpid() % 200 * 40  # test runs side by side stay apart
    for port in range(first, first + 1000, 2):
        with socket.socket() as one, socket.socket() as two:
            if one.connect_ex(("127.0.0.1", port)) and two.connect_ex(("127.0.0.1", port + 1)):
                found.append(port)
        if len(found) == count:
            return found
    raise RuntimeError("no free ports")
