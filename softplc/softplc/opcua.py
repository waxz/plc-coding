"""The soft CPU's tags over OPC UA, named as an S7-1500 names them: namespace
http://www.siemens.com/simatic-s7-opcua, NodeIds such as ns=N;s="Cmd"."start". bridge/plc.py's
OpcUaLink (plc-coding), the web monitor and the test scripts then reach it as they reach PLCSIM or a PLC.

The CPU runs in real time here (one cycle per cycle time, by the wall clock). A value a client writes is
taken over before the next cycle; the CPU's values are published after each cycle.
"""
import threading
import time

SIEMENS_URI = "http://www.siemens.com/simatic-s7-opcua"  # where an S7-1500 keeps its tags

TYPES = {"Bool": "Boolean", "SInt": "SByte", "Int": "Int16", "DInt": "Int32", "LInt": "Int64",
         "USInt": "Byte", "UInt": "UInt16", "UDInt": "UInt32", "ULInt": "UInt64", "Byte": "Byte",
         "Word": "UInt16", "DWord": "UInt32", "LWord": "UInt64", "Real": "Float", "LReal": "Double",
         "Time": "Int32", "LTime": "Int64", "String": "String", "Char": "String"}


class Server:
    def __init__(self, cpu, host="127.0.0.1", port=4840, say=print):
        self.cpu, self.host, self.port, self.say = cpu, host, port, say
        self.thread, self.server, self.error = None, None, None
        self.stopping = False
        self.asked = None  # "stop" or "start", done between two cycles

    def start(self):
        try:
            from asyncua import ua
            from asyncua.sync import Server as UaServer  # runs its own event loop thread
        except ImportError:
            raise RuntimeError("serving over OPC UA needs asyncua: pip install asyncua "
                               "(check and test run without it)") from None
        server = UaServer()  # has a thread of its own from here on: it must be stopped, or the process never ends
        try:
            self._serve(server, ua)
        except Exception as error:
            server.tloop.stop()
            raise RuntimeError(f"OPC UA on port {self.port}: {error}") from error
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def _serve(self, server, ua):
        server.set_endpoint(f"opc.tcp://{self.host}:{self.port}/")
        server.set_server_name("plc-coding softplc")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        namespace = server.register_namespace(SIEMENS_URI)
        folder = server.nodes.objects.add_folder_with_id(ua.NodeId("PLC", namespace), ua.QualifiedName("PLC", namespace))
        self.nodes, unserved = [], []
        for name, get, put, type_ in self.cpu.leaves():
            variant = getattr(ua.VariantType, TYPES.get(type_, "Int32"))
            value = get()
            if value is None:  # a type that has no value of its own here: the others are served all the same
                unserved.append(name)
                continue
            node = folder.add_variable_with_id(ua.NodeId(name, namespace), ua.QualifiedName(name, namespace),
                                               ua.Variant(value, variant))
            node.set_writable()
            self.nodes.append([node, get, put, variant, value])
        server.start()
        self.server = server
        self.say(f"softplc: OPC UA on opc.tcp://{self.host}:{self.port}, {len(self.nodes)} tags, "
                 f"cycle {self.cpu.cycle_ms} ms")
        if unserved:
            self.say(f"softplc: without a value, so not served: {', '.join(unserved[:10])}{' ...' if len(unserved) > 10 else ''}")

    def _run(self):
        from asyncua import ua
        begin = time.monotonic()
        try:
            while not self.stopping:
                for entry in self.nodes:  # what a client wrote since the last publish
                    node, get, put, variant, published = entry
                    seen = node.read_value()
                    if seen != published:
                        put(seen)
                        entry[4] = get()
                self.cpu.now_ms = (time.monotonic() - begin) * 1000
                asked, self.asked = self.asked, None
                if asked == "stop" and self.cpu.state == "RUN":
                    self.cpu.stop("stopped by the user")
                    self.cpu.outputs[:] = bytes(len(self.cpu.outputs))  # as a CPU in STOP: outputs off
                elif asked == "start" and self.cpu.state != "RUN":
                    self.cpu.resume()
                self.cpu.cycle()
                for entry in self.nodes:
                    node, get, put, variant, published = entry
                    value = get()
                    if value != published:
                        node.write_value(value, variant)
                        entry[4] = value
                time.sleep(self.cpu.cycle_ms / 1000)
        except Exception as error:  # noqa: BLE001 - kept for whoever checks the server
            self.error = error
            self.cpu.stop(f"OPC UA server: {error}")

    def stop(self):
        self.stopping = True
        if self.thread:
            self.thread.join(10)
        if self.server:
            self.server.stop()
