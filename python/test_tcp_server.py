import socket
import unittest

from workflow_tcp_plcsim import MAIN, TELEGRAM, Server


class ServerTests(unittest.TestCase):
    def test_replies_and_counts_echoes(self):
        server = Server("127.0.0.1", 0)
        self.addCleanup(server.close)
        with socket.create_connection(server.address, timeout=5) as plc:
            value = 0
            for sequence in (1, 2, 3):
                telegram = TELEGRAM.pack(sequence, value)
                plc.sendall(telegram[:3])  # TCP may split a telegram
                plc.sendall(telegram[3:])
                reply = b""
                while len(reply) < TELEGRAM.size:
                    reply += plc.recv(TELEGRAM.size - len(reply))
                self.assertEqual((sequence, 2 * sequence), TELEGRAM.unpack(reply))
                value = TELEGRAM.unpack(reply)[1]
        self.assertEqual([(1, 0), (2, 2), (3, 4)], server.telegrams)
        self.assertEqual(2, server.confirmed)

    def test_main_block_holds_the_server_address(self):
        text = MAIN.format("192", "168", "10", "2", port=2000)
        self.assertIn("ip1 := 192, ip2 := 168, ip3 := 10, ip4 := 2, port := 2000", text)


if __name__ == "__main__":
    unittest.main()
