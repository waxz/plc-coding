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
         "Time": "Int32", "LTime": "Int64", "String": "String", "Char": "String", "WString": "String", "WChar": "String"}


class Server:
    def __init__(self, cpu, host="127.0.0.1", port=4840, say=print, links=()):
        self.links = list(links)  # other ways in (s7.S7Server), started already: served around the same cycles
        self.slow = False
        self.cpu, self.host, self.port, self.say = cpu, host, port, say
        self.thread, self.server, self.error = None, None, None
        self.stopping = False
        self.asked = None  # "stop" or "start", done between two cycles
        self.times = [0.0, 0.0, 0.0, 0]  # the program's cycle on this PC, ms: last, longest, sum; and how many
        self.fixed = None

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
                started = time.monotonic()
                for link in self.links:
                    link.before_cycle()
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
                ran, before = time.perf_counter(), self.cpu.cycles
                self.cpu.cycle()
                if self.cpu.cycles != before:  # not in STOP
                    took = (time.perf_counter() - ran) * 1000
                    last, longest, total, count = self.times
                    self.times = [took, max(longest, took), total + took, count + 1]
                for entry in self.nodes:
                    node, get, put, variant, published = entry
                    value = get()
                    if value != published:
                        node.write_value(value, variant)
                        entry[4] = value
                for link in self.links:
                    link.after_cycle()
                self._pace(time.monotonic() - started)
        except Exception as error:  # noqa: BLE001 - kept for whoever checks the server
            self.error = error
            self.cpu.stop(f"OPC UA server: {error}")

    def status(self):
        """For the editor's status rows (status.py)."""
        from . import status
        if self.fixed is None:
            self.fixed = status.sizes(self.cpu)
        last, longest, total, count = self.times
        found = {**self.fixed, "cycle_ms": self.cpu.cycle_ms, "last_ms": last, "longest_ms": longest,
                 "average_ms": total / count if count else 0.0, "cycles": self.cpu.cycles,
                 "modeled_ms": self.cpu.longest_cycle_ms if self.cpu.meter else None,
                 "max_cycle_ms": self.cpu.meter.max_cycle_ms if self.cpu.meter else None,
                 "process_bytes": status.process_bytes()}
        for link in self.links:
            if hasattr(link, "status"):
                found["io"] = link.status()
        return found

    def _pace(self, spent):
        """Waits for the rest of the cycle: the minimum cycle time, or what the CPU type would take."""
        period = max(self.cpu.cycle_ms, getattr(self.cpu, "last_cycle_ms", 0)) / 1000
        if getattr(self.cpu, "meter", None) and spent > period and not self.slow:
            self.slow = True
            self.say(f"softplc: this PC needs {spent * 1000:.0f} ms for a cycle that a CPU {self.cpu.meter.type.name} "
                     f"would do in {period * 1000:.0f} ms: time runs slower here than on the CPU")
        time.sleep(max(0.001, period - spent))  # never none: requests are answered between cycles

    def stop(self):
        self.stopping = True
        if self.thread:
            self.thread.join(10)
        if self.server:
            self.server.stop()
        for link in self.links:
            link.stop()
