"""Offscreen Qt integration with the normal writer and connect callback."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import tempfile
import csv
import json
import time
import unittest
from unittest.mock import Mock,patch

try:
    from python.experiment_gui import Lab, Writer, W
except ImportError:
    Lab=None
from python.recorder import Session
from python.simulator import generate

@unittest.skipIf(Lab is None,"Install requirements for Qt integration")
class GuiTest(unittest.TestCase):
    def test_hardware_reference_records_mqtt_in_separate_directory(self):
        from pathlib import Path
        app=W.QApplication.instance() or W.QApplication([])
        lab=Lab(False,hardware_simulated=True)
        topic="test/v2/xyz"
        previous=Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                cfg=dict(MQTT_HOST="test.invalid",MQTT_PORT=1883,MQTT_USER="",MQTT_PASSWORD="",MQTT_TOPIC=topic)
                with patch("python.experiment_gui.mqtt.Client") as client, patch("python.experiment_gui.settings",return_value=cfg):
                    lab.connect_source()
                    client.return_value.connect_async.assert_called_once_with("test.invalid",1883)
                with patch.object(W.QDialog,"exec",return_value=1):
                    lab.start()
                lab.on_message(lab.client,None,Mock(topic=topic,payload=next(generate(1,1,False))[1]))
                lab.finish()
                self.assertEqual(lab.path.parent,Path("hardware_simulated_experiments"))
                self.assertEqual(json.loads((lab.path/"metadata.json").read_text())["source"],"HARDWARE_SIMULATED")
                self.assertEqual(json.loads((lab.path/"report.json").read_text())["packets"],1)
            finally:
                lab.finish()
                lab.close()
                os.chdir(previous)

    def test_reconnect_and_record(self):
        app=W.QApplication.instance() or W.QApplication([])
        lab=Lab(False)
        client=Mock()
        lab.topic="test/v2/xyz"
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True)
            lab.path=s.path
            lab.writer=w=Writer(s)
            w.start()
            try:
                lab.on_connect(client,None,None,0,None)
                lab.on_disconnect(client,None,None,"disconnect",None)
                lab.on_connect(client,None,None,0,None)
                self.assertEqual(client.subscribe.call_count,2)
                for _,payload in generate(6,1,False):
                    lab.on_message(client,None,Mock(topic=lab.topic,payload=payload))
                lab.mark("Пуск")
                end=time.monotonic()+5
                while time.monotonic()<end:
                    app.processEvents();time.sleep(.02)
                    if w.snapshot and w.snapshot[3]:break
                lab.refresh()
                self.assertEqual(lab.log.count(),1)
                lab.log.setCurrentRow(0)
                with patch.object(W.QInputDialog,"getDouble",return_value=(.25,True)):
                    lab.correct()
                self.assertEqual(w.snapshot[4]["samples"],600)
                self.assertTrue(lab.plots[2].lines)
            finally:
                lab.finish()
                lab.close()
            self.assertFalse(w.errors)
            with (s.path/"events.csv").open(encoding="utf-8",newline="") as stream:
                first,fix=csv.DictReader(stream)
                self.assertEqual(fix["label"],first["label"])
                self.assertEqual(fix["replaces_event_id"],first["event_id"])
            self.assertTrue((s.path/"report.json").exists())

    def test_disk_failure_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True)
            w=Writer(s)
            with patch.object(s.tables["raw_data"],"row",side_effect=OSError("injected disk error")):
                w.post("packet",next(generate(1))[1]);w.start();w.join(3)
            self.assertFalse(w.is_alive())
            self.assertTrue(all(t.file.closed for t in s.tables.values()))
            self.assertEqual(json.loads((s.path/"report.json").read_text(encoding="utf-8"))["status"],"failed")
