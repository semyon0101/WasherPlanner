"""Loopback MQTT 3.1.1 broker fixture for the Paho reconnect path."""
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from python.experiment_gui import Lab,W,Writer
from python.recorder import Session
from python.protocol import Frame

def receive_packet(connection):
    def exact(n):
        buf=bytearray()
        while len(buf)<n:
            chunk=connection.recv(n-len(buf))
            if not chunk:raise EOFError("Unexpected TCP close")
            buf.extend(chunk)
        return bytes(buf)
    header=exact(1)[0]
    size=0
    for shift in range(0,28,7):
        digit=exact(1)[0]
        size+=(digit&127)<<shift
        if digit<128:return header,exact(size)
    raise ValueError("Invalid MQTT remaining length")

class ReconnectTest(unittest.TestCase):
    def test_subscribe_again_after_tcp_drop(self):
        app=W.QApplication.instance() or W.QApplication([])
        topic=b"test/xyz"
        with socket.socket() as listener,tempfile.TemporaryDirectory() as tmp:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            listener.settimeout(8)
            lab=Lab(False)
            lab.writer=writer=Writer(Session(tmp,{},simulated=True))
            writer.start()
            cfg=dict(MQTT_HOST="127.0.0.1",MQTT_PORT=listener.getsockname()[1],MQTT_USER="",MQTT_PASSWORD="",MQTT_TOPIC=topic.decode())
            try:
                with patch("python.experiment_gui.settings",return_value=cfg):
                    lab.connect_source()
                for number in (0,2):
                    with listener.accept()[0] as sock:
                        sock.settimeout(4)
                        self.assertEqual(receive_packet(sock)[0],16)
                        sock.sendall(bytes.fromhex("20020000"))
                        kind,sub=receive_packet(sock)
                        self.assertEqual(kind,0x82)
                        self.assertIn(topic+b"/gateway",sub)
                        sock.sendall(bytes.fromhex("9004")+sub[:2]+bytes(2))
                        data=Frame(0,3,1,1,number,number,10000*number,0,0,0,((0,-4,0,16384),)).encode()
                        body=len(topic).to_bytes(2,"big")+topic+data
                        sock.sendall(bytes([48,len(body)])+body)
                        end=time.monotonic()+3
                        while writer.s.counts["samples"]<1+number//2 and time.monotonic()<end:
                            app.processEvents();time.sleep(.01)
                        self.assertEqual(writer.s.counts["samples"],1+number//2)
                    # Socket closes here, Paho must reconnect and resubscribe on its own.
            finally:
                lab.finish();lab.close()
            self.assertEqual(writer.s.counts["missing_packets"],1)
            self.assertIn("disconnect",(writer.s.path/"diagnostics.csv").read_text())
