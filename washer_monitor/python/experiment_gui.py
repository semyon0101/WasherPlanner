"""Run with python -m python.experiment_gui [--simulate]."""
import argparse
import os
import queue
import shutil
import sys
import threading
import time
from collections import deque
from pathlib import Path

import paho.mqtt.client as mqtt
from PyQt5 import QtCore,QtWidgets as W
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure

from .config import settings
from .recorder import Session,utc
from .simulator import generate

LABELS="Начало фонового измерения|Запуск программы|Набор воды|Начало основной стирки|Остановка барабана|Возобновление вращения|Полоскание|Слив воды|Перераспределение белья|Начало отжима|Окончание отжима|Конец программы|Извлечение белья|Включение соседней машины|Внешнее касание или удар|Неизвестный этап|Другое событие".split("|")

class Writer(threading.Thread):
    def __init__(self,session):
        super().__init__()
        self.s=session
        self.inbox=queue.Queue(maxsize=4096)
        self.snapshot=None
        self.errors=""
        self.lost=0
        self.last_packet=0
        self.history=deque(maxlen=1800)
        self.marks=deque(maxlen=300)
        self.stopping=threading.Event()
        self.lock=threading.Lock()

    def post(self,kind,value,stamp=None):
        with self.lock:
            if self.stopping.is_set():
                return False
            try:
                self.inbox.put_nowait((kind,value,self.s.elapsed(),stamp or utc()))
            except queue.Full:
                self.lost+=1
                return False
            return True

    def stop(self):
        with self.lock:
            self.stopping.set()

    def run(self):
        published=last_lost=0
        try:
            while not self.stopping.is_set() or not self.inbox.empty():
                try:
                    kind,value,elapsed,stamp=self.inbox.get(timeout=.25)
                except queue.Empty:
                    kind=None
                if kind=="packet":
                    previous=self.s.latest
                    n=self.s.counts["samples"]
                    self.s.ingest(value,elapsed,stamp)
                    if self.s.counts["samples"]>n:
                        self.last_packet=self.s.start+elapsed
                    if previous is not self.s.latest:
                        self.history.append(self.s.latest[0])
                elif kind=="event":
                    label,typ,conf,comment,at,old=value
                    at=elapsed if at is None else at
                    ident=self.s.event(label,typ,conf,comment,at,old,stamp)
                    if old:
                        self.marks=deque((m for m in self.marks if m[0]!=old),maxlen=300)
                    self.marks.append((ident,at,label,typ,conf,comment))
                elif kind=="diag":
                    self.s.diagnostic("transport",value,elapsed)
                if self.lost!=last_lost:
                    last_lost=self.lost
                    self.s.diagnostic("input_queue_drops",last_lost)
                if time.monotonic()-published>=.5:
                    self.snapshot=(list(self.s.live),self.s.latest,list(self.history),list(self.marks),dict(self.s.counts))
                    self.s.flush()
                    published=time.monotonic()
        except Exception as exc:
            self.errors=f"Ошибка записи: {exc}"
            self.stop()
        finally:
            try:
                try:
                    if self.errors:self.s.diagnostic("writer_error",self.errors)
                finally:
                    self.s.close(self.errors)
            except OSError as exc:
                self.errors=self.errors or str(exc)

class Lab(W.QMainWindow):
    def __init__(self,simulate,*,hardware_simulated=False):
        super().__init__()
        self.simulate=simulate
        self.hardware_simulated=hardware_simulated
        self.client=self.writer=self.path=None
        self.connected=False
        self.closing=False
        title="Washing Machine Lab"+(" — SIMULATED" if simulate else "")
        self.setWindowTitle(title+(" — HARDWARE_SIMULATED" if hardware_simulated else ""))
        self.resize(1250,850)
        base=W.QWidget()
        self.setCentralWidget(base)
        layout=W.QVBoxLayout(base)
        self.status=W.QLabel("Ожидание подключения")
        layout.addWidget(self.status)
        buttons=W.QHBoxLayout()
        layout.addLayout(buttons)
        for caption,callback in [("Подключиться",self.connect_source),("Начать эксперимент",self.start),
                ("Завершить",self.request_finish),("Комментарий",lambda:self.mark("Комментарий")),
                ("Папка",self.folder),("Экспорт ZIP",self.export)]:
            b=W.QPushButton(caption); b.clicked.connect(callback); buttons.addWidget(b)
        self.axes_on=[]
        for name in "XYZ":
            box=W.QCheckBox(name);box.setChecked(True);buttons.addWidget(box);self.axes_on.append(box)
        self.span=W.QSpinBox(); self.span.setRange(2,30);self.span.setValue(15);self.span.setSuffix(" с");buttons.addWidget(self.span)
        self.freeze=W.QCheckBox("Зафиксировать графики");buttons.addWidget(self.freeze)
        splitter=W.QSplitter();layout.addWidget(splitter)
        left=W.QWidget(); left_layout=W.QVBoxLayout(left)
        self.figure=Figure(constrained_layout=True)
        self.plots=self.figure.subplots(3,2).ravel()
        self.canvas=FigureCanvasQTAgg(self.figure)
        self.toolbar=NavigationToolbar2QT(self.canvas,self)
        left_layout.addWidget(self.toolbar);left_layout.addWidget(self.canvas);splitter.addWidget(left)
        right=W.QWidget(); controls=W.QVBoxLayout(right);splitter.addWidget(right)
        self.label=W.QComboBox();self.label.setEditable(True);self.label.addItems(LABELS);controls.addWidget(self.label)
        self.typ=W.QComboBox();self.typ.addItems(["instant","state","uncertain"]);controls.addWidget(self.typ)
        self.conf=W.QComboBox();self.conf.addItems(["high","medium","low"]);controls.addWidget(self.conf)
        grid=W.QGridLayout(); controls.addLayout(grid)
        for i,label in enumerate(LABELS):
            b=W.QPushButton(label)
            if i<9:b.setShortcut("Alt+"+str(i+1))
            b.clicked.connect(lambda _,v=label:self.mark(v));grid.addWidget(b,i//2,i%2)
        b=W.QPushButton("Записать выбранную метку");b.clicked.connect(lambda:self.mark(self.label.currentText()));controls.addWidget(b)
        self.log=W.QListWidget();controls.addWidget(self.log)
        b=W.QPushButton("Исправить выбранную метку");b.clicked.connect(self.correct);controls.addWidget(b)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(750)

    def connect_source(self):
        if self.simulate:self.connected=True;return
        if self.client:return
        try:
            cfg=settings()
            self.topic=cfg["MQTT_TOPIC"]
            c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            c.username_pw_set(cfg["MQTT_USER"],cfg["MQTT_PASSWORD"])
            c.on_connect=self.on_connect
            c.on_disconnect=self.on_disconnect
            c.on_message=self.on_message
            c.reconnect_delay_set(1,30)
            c.connect_async(cfg["MQTT_HOST"],int(cfg["MQTT_PORT"]))
            c.loop_start()
            self.client=c
        except Exception as exc:
            W.QMessageBox.warning(self,"MQTT",str(exc))

    def on_connect(self,c,userdata,flags,reason,properties):
        self.connected=reason==0
        if self.connected:
            c.subscribe([(self.topic,0),(self.topic+"/gateway",0)])
        w=self.writer
        if w:w.post("diag","connected="+str(self.connected))

    def on_disconnect(self,c,userdata,flags,reason,properties):
        self.connected=False
        w=self.writer
        if w:w.post("diag","disconnect "+str(reason))

    def on_message(self,c,userdata,msg):
        w=self.writer
        if w:
            if msg.topic==self.topic:w.post("packet",bytes(msg.payload))
            else:w.post("diag",msg.payload[:1024].decode("utf-8","replace"))

    def start(self):
        if self.writer:return
        form=W.QDialog(self);form.setWindowTitle("Параметры эксперимента")
        fields={}
        layout=W.QFormLayout(form)
        size=W.QComboBox();size.addItems(["256","512","1024","2048"]);size.setCurrentText("512")
        hop=W.QSpinBox();hop.setRange(1,256);hop.setValue(100)
        size.currentTextChanged.connect(lambda text:hop.setMaximum(int(text)))
        layout.addRow("Окно БПФ, отсчёты",size);layout.addRow("Шаг, отсчёты",hop)
        for name,title in zip("machine_id manufacturer model program temperature_c spin_rpm load_kg fabric position orientation mounting notes".split(),
            "Машина|Производитель|Модель|Программа|Температура, °C|Отжим, об/мин|Масса белья, кг|Тип белья|Положение|Ориентация осей|Крепление|Примечания".split("|")):
            fields[name]=W.QLineEdit();layout.addRow(title,fields[name])
        ok=W.QDialogButtonBox(W.QDialogButtonBox.Ok|W.QDialogButtonBox.Cancel)
        ok.accepted.connect(form.accept);ok.rejected.connect(form.reject);layout.addRow(ok)
        if not form.exec():return
        try:
            root="simulated_experiments" if self.simulate else "experiments"
            if self.hardware_simulated:
                root="hardware_simulated_experiments"
            s=Session(root,{k:v.text() or None for k,v in fields.items()},simulated=self.simulate,
                hardware_simulated=self.hardware_simulated,size=int(size.currentText()),hop=hop.value())
        except OSError as exc:
            W.QMessageBox.critical(self,"Создание записи",str(exc));return
        self.path=s.path;self.log.clear()
        self.writer=Writer(s);self.writer.start()
        if self.simulate:
            self.connected=True
            def replay(writer):
                for elapsed,data in generate(6*3600):
                    if writer.stopping.wait(max(0,elapsed-writer.s.elapsed())):break
                    writer.post("packet",data)
            threading.Thread(target=replay,args=(self.writer,),daemon=True).start()

    def mark(self,label):
        w=self.writer
        if not w:return
        at=w.s.elapsed()
        observed_utc=utc()
        comment=""
        if label in ("Комментарий","Другое событие"):
            comment,ok=W.QInputDialog.getText(self,label,"Текст")
            if not ok:return
        if not w.post("event",(label,self.typ.currentText(),self.conf.currentText(),comment,at,""),observed_utc):
            W.QMessageBox.warning(self,"Разметка","Очередь недоступна, метка не записана")

    def correct(self):
        item=self.log.currentItem()
        if not item or not self.writer:return
        ident,at,label,typ,conf,comment=item.data(QtCore.Qt.UserRole)
        new,ok=W.QInputDialog.getDouble(self,"Исправление",label+" — время, с",at,-86400,1e7,3)
        if ok and not self.writer.post("event",(label,typ,conf,comment,new,ident)):
            W.QMessageBox.warning(self,"Разметка","Метка не записана")

    def request_finish(self):
        if self.writer:
            self.writer.stop()
            QtCore.QTimer.singleShot(50,self.wait_for_writer)

    def wait_for_writer(self):
        if not self.writer:return
        if self.writer.is_alive():
            self.status.setText(f"Сохранение записи, в очереди {self.writer.inbox.qsize()}")
            QtCore.QTimer.singleShot(100,self.wait_for_writer)
            return
        self.finish()
        if self.closing:self.close()

    def finish(self):
        if self.writer:
            w=self.writer;w.stop();w.join();self.writer=None
            self.status.setText(w.errors or "Запись завершена: "+str(self.path))
            if w.errors:W.QMessageBox.critical(self,"Запись",w.errors)

    def folder(self):
        if self.path:os.startfile(self.path.resolve())

    def export(self):
        if self.writer or not self.path:return
        name,_=W.QFileDialog.getSaveFileName(self,"Архив",self.path.name+".zip","ZIP (*.zip)")
        if name:
            if Path(name).resolve().is_relative_to(self.path.resolve()):
                W.QMessageBox.warning(self,"Экспорт","Сохраните ZIP вне папки эксперимента");return
            shutil.make_archive(str(Path(name).with_suffix("")),"zip",self.path.parent,self.path.name)

    def refresh(self):
        w=self.writer
        if not w:
            if not self.path:self.status.setText("MQTT подключён" if self.connected else "Ожидание подключения")
            return
        if w.errors:self.status.setText(w.errors);return
        snap=w.snapshot
        if not snap:return
        raw,latest,history,marks,counts=snap
        fresh=time.monotonic()-w.last_packet<2
        key=raw[-1][0] if raw else None
        history=[h for h in history if (h["sensor_id"],h["boot_id"])==key]
        if latest and (latest[0]["sensor_id"],latest[0]["boot_id"])!=key:latest=None
        f=latest[0] if latest else {}
        rms=f.get("rms_total_g");peak=f.get("dominant_frequency_total_hz")
        amplitude=f"{rms:.4g} g" if rms is not None else "—"
        frequency=f"{peak:.3g} Гц" if peak is not None else "—"
        self.status.setText(f"{'SIMULATED' if self.simulate else 'MQTT'} {'онлайн' if self.connected else 'отключён'} | "
            f"{'поток' if fresh else 'НЕТ ДАННЫХ — последние значения'} {key} | {w.s.elapsed():.1f} с | "
            f"{f.get('sample_rate_hz',0):.2f} Гц | пакеты {counts['packets']} | пропуски {counts['missing_packets']} | "
            f"клиппинг {counts['saturated']} | I²C {counts['i2c_errors']} | брак пакетов {counts['invalid_packets']} | "
            f"RMS {amplitude}, пик {frequency} | {self.path}")
        current=self.log.currentRow()
        self.log.clear()
        for m in marks:
            item=W.QListWidgetItem(f"{m[1]:.2f} с  {m[2]}");item.setData(QtCore.Qt.UserRole,m);self.log.addItem(item)
        self.log.setCurrentRow(current)
        if self.toolbar.mode or self.freeze.isChecked():return
        for ax in self.plots:ax.clear()
        if raw:
            rows=[r for r in raw if r[0]==key and r[1]>=raw[-1][1]-self.span.value()]
            for i,axis in enumerate("XYZ"):
                if not self.axes_on[i].isChecked():continue
                xs=[];ys=[]
                mean=sum(r[2][i] for r in rows)/len(rows)
                previous=None
                for _,t,axes,index in rows:
                    if previous is not None and index!=previous+1:
                        xs.append(t);ys.append(float("nan"))
                    xs.append(t);ys.append(axes[i]);previous=index
                self.plots[0].plot(xs,ys,label=axis)
                self.plots[1].plot(xs,[y-mean for y in ys])
                if latest and latest[2]:self.plots[2].plot(latest[1],latest[2][i])
            if self.plots[0].lines:self.plots[0].legend()
        for ax,field in zip(self.plots[3:5],["dominant_frequency_total_hz","rms_total_g"]):
            ax.plot([h["window_center_s"] for h in history],[h.get(field) for h in history])
        for _,at,label,*_fields in marks:self.plots[5].plot(at,label,"|")
        for ax,title in zip(self.plots,["Ax, Ay, Az (g)","Центрированное ускорение (g)","Амплитуда (g)","Доминирующая частота (Гц)","RMS (g)","События"]):
            ax.set_title(title);ax.set_xlabel("Частота (Гц)" if ax==self.plots[2] else "Время (с)")
        self.canvas.draw_idle()

    def closeEvent(self,event):
        if self.writer:
            if not self.closing and W.QMessageBox.question(self,"Завершение","Сохранить и завершить запись?")==W.QMessageBox.Yes:
                self.closing=True
                self.request_finish()
            event.ignore()
            return
        if self.client:self.client.disconnect();self.client.loop_stop()
        event.accept()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    source=p.add_mutually_exclusive_group()
    source.add_argument("--simulate",action="store_true")
    source.add_argument("--hardware-simulated",action="store_true",help="Record ESP32 reference data over MQTT")
    args=p.parse_args()
    app=W.QApplication(sys.argv);lab=Lab(args.simulate,hardware_simulated=args.hardware_simulated);lab.show();sys.exit(app.exec())
