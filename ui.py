import queue
import threading
import customtkinter as c
import audio_capture
import transcriber


def background(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


class App(c.CTk):
    def __init__(self):
        super().__init__()
        self.title("QuizVoice Text  ·  Расшифровка речи")
        self.geometry("560x660")
        self.minsize(480, 610)
        self.attributes("-topmost", True)
        self.attributes("-alpha", .96)
        self.events = queue.Queue()
        self.audio = transcriber.Jobs()
        self.epoch = 0
        self.level = 0
        self.stop = None
        self.inputs = audio_capture.DEFAULTS.copy()
        self.status = c.StringVar(value="Выберите источник звука и нажмите «Старт»")
        self.top = c.BooleanVar(value=True)
        self.tabs = c.CTkTabview(self)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=5)
        page = self.tabs.add("Текст")
        settings = c.CTkScrollableFrame(self.tabs.add("Настройки"))
        settings.pack(fill="both", expand=True)
        source_row = c.CTkFrame(page, fg_color="transparent")
        source_row.pack(fill="x", pady=(5,0))
        self.device = c.CTkOptionMenu(source_row, values=list(self.inputs), dynamic_resizing=False)
        self.device.pack(side="left", fill="x", expand=True)
        self.update_devices = c.CTkButton(source_row, width=88, text="Обновить",
                                         fg_color="#394963", command=self.refresh)
        self.update_devices.pack(side="right", padx=(6,0))
        row = c.CTkFrame(page, fg_color="transparent")
        row.pack(fill="x", pady=6)
        self.start = c.CTkButton(row, text="Старт", width=90, command=self.toggle)
        self.start.pack(side="left")
        self.force_btn = c.CTkButton(row, text="Распознать сейчас", command=self.flush)
        self.force_btn.pack(side="left", padx=8)
        c.CTkSwitch(row, text="Поверх окон", variable=self.top,
                    command=lambda:self.attributes("-topmost", self.top.get())).pack(side="right")
        self.bar = c.CTkProgressBar(page, progress_color="#35d4c6")
        self.bar.pack(fill="x", pady=6)
        self.draft = c.CTkTextbox(page, height=62, wrap="word", text_color="#69E5DB",
                                  font=("Segoe UI", 15), fg_color="#142D35")
        self.draft.pack(fill="x")
        self.show_draft("")
        c.CTkLabel(page, text="Транскрибация  ·  можно исправить вручную").pack(anchor="w")
        self.box = c.CTkTextbox(page, height=240, wrap="word", font=("Segoe UI", 17))
        self.box.pack(fill="both", expand=True)
        row = c.CTkFrame(page, fg_color="transparent")
        row.pack(fill="x", pady=8)
        c.CTkButton(row, text="Копировать", width=118, command=self.copy_text).pack(side="left")
        c.CTkButton(row, text="Сохранить TXT", width=125, command=self.save_text).pack(side="left", padx=8)
        c.CTkButton(row, text="Очистить", width=100, fg_color="#394963", command=self.clear).pack(side="right")
        self.profile = self.menu(settings, "Режим звука · меняется на паузе", list(audio_capture.PROFILES))
        self.model = self.menu(settings, "Whisper", ["small","base","medium"])
        self.compute = self.menu(settings, "Вычисления", ["cpu","cuda"])
        c.CTkLabel(settings, text="Прозрачность окна").pack(anchor="w")
        slider = c.CTkSlider(settings, from_=.65, to=1, command=lambda x:self.attributes("-alpha",x))
        slider.set(.96)
        slider.pack(fill="x")
        c.CTkLabel(self, textvariable=self.status, wraplength=450).pack(pady=5)
        self.bind("<Control-s>", lambda e:self.save_text())
        self.protocol("WM_DELETE_WINDOW", self.close)
        background(self.stt)
        self.after(80,self.poll)
        self.refresh()

    def menu(self, parent, label, values):
        c.CTkLabel(parent, text=label).pack(anchor="w")
        field = c.CTkOptionMenu(parent, values=values, dynamic_resizing=False)
        field.pack(fill="x", pady=(0,5))
        return field

    def refresh(self):
        def find():
            try:
                self.events.put(("devices",audio_capture.devices()))
            except Exception:
                self.events.put(("status","Ошибка WASAPI. Подключите устройство и обновите список."))
                self.events.put(("devices",{}))
        if self.stop is None:
            self.update_devices.configure(state="disabled")
            background(find)

    def toggle(self):
        if self.stop is not None:
            self.stop.set()
            self.start.configure(state="disabled")
            return
        self.stop = threading.Event()
        self.force = threading.Event()
        self.device.configure(state="disabled")
        self.update_devices.configure(state="disabled")
        self.start.configure(text="Пауза")
        for field in (self.profile,self.model,self.compute):
            field.configure(state="disabled")
        self.status.set("Запускаю WASAPI…")
        self.audio.put(self.epoch,(self.model.get(),self.compute.get()),None)
        background(self.listen,self.inputs[self.device.get()],self.stop,self.force,
                   (self.model.get(),self.compute.get()),self.epoch,self.profile.get())

    def listen(self,source,stop,force,config,epoch,profile):
        def submit(data, draft=False):
            if epoch == self.epoch and not self.audio.put(epoch,config,data,draft):
                self.events.put(("status","Очередь заполнена, фраза пропущена. Выберите base."))
        try:
            audio_capture.capture(source,stop,force,submit,
                lambda msg:self.events.put(("status",msg)),lambda v:setattr(self,"level",v),
                lambda data:submit(data,True), profile)
            self.events.put(("status","Пауза"))
        except Exception as exc:
            hint = "Проверьте доступ Windows к микрофону." if source[0] else "Проверьте аудиовыход."
            self.events.put(("status",hint+" "+str(exc)[:110]))
        finally:
            self.events.put(("ended",))

    def flush(self):
        if self.stop is not None:
            self.force.set()
        else:
            self.status.set("Сначала нажмите «Старт».")

    def stt(self):
        loaded = model = None
        while True:
            epoch, config, data, draft = self.audio.get()
            if epoch != self.epoch:
                continue
            try:
                if loaded != config:
                    self.events.put(("status","Загружаю Whisper "+config[0]+"…"))
                    model = transcriber.load(*config)
                    loaded = config
                if data is None:
                    if self.stop is not None and epoch == self.epoch:
                        self.events.put(("status","Whisper готов · ожидаю речь"))
                    continue
                line = transcriber.recognize(model,data,draft=draft)
                self.events.put(("draft" if draft else "line",epoch,line))
            except Exception as exc:
                self.events.put(("draft",epoch,""))
                self.events.put(("status","Ошибка Whisper. Проверьте сеть, модель и режим CPU. "+str(exc)[:100]))

    def copy_text(self):
        text = self.box.get("1.0","end-1c").strip()
        if not text:
            self.status.set("Дождитесь готового текста.")
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.status.set("Текст скопирован")
        except Exception:
            self.status.set("Буфер обмена занят. Повторите попытку.")

    def save_text(self):
        from tkinter import filedialog
        from pathlib import Path
        text = self.box.get("1.0","end-1c").strip()
        if not text:
            self.status.set("Дождитесь готового текста.")
            return
        name = filedialog.asksaveasfilename(parent=self, defaultextension=".txt",
                filetypes=[("Текстовый документ", "*.txt")], initialfile="Расшифровка.txt")
        if name:
            try:
                Path(name).write_text(text+"\n", encoding="utf-8-sig")
                self.status.set("Сохранено · "+Path(name).name)
            except OSError:
                self.status.set("Запись не удалась. Выберите другую папку.")

    def show_draft(self, text):
        self.draft.configure(state="normal")
        self.draft.delete("1.0","end")
        self.draft.insert("1.0", "Сейчас  ·  "+text if text else "Здесь появится текст во время речи")
        self.draft.see("end-1c")
        self.draft.configure(state="disabled")

    def clear(self):
        self.epoch += 1
        self.audio.clear()
        self.show_draft("")
        self.box.delete("1.0","end")
        self.restart = self.stop is not None and not self.stop.is_set()
        if self.restart:
            self.toggle()
        self.status.set("Контекст очищен")

    def poll(self):
        self.bar.set(self.level)
        while not self.events.empty():
            event,*data = self.events.get_nowait()
            if event == "devices":
                current = self.device.get()
                self.inputs = {**audio_capture.DEFAULTS,**data[0]}
                self.device.configure(values=list(self.inputs))
                self.device.set(current if current in self.inputs else next(iter(self.inputs)))
                if self.stop is None:
                    self.update_devices.configure(state="normal")
            elif event == "status":
                self.status.set(data[0])
            elif event == "ended":
                self.stop = None
                self.level = 0
                self.device.configure(state="normal")
                for field in (self.profile,self.model,self.compute):
                    field.configure(state="normal")
                self.update_devices.configure(state="normal")
                self.start.configure(text="Старт",state="normal")
                if getattr(self,"restart",False):
                    self.restart = False
                    self.toggle()
            elif event == "draft" and data[0] == self.epoch:
                self.show_draft(data[1])
            elif event == "line" and data[0] == self.epoch:
                self.show_draft("")
                self.status.set("Фраза обработана" if data[1] else "Речь не распознана")
                if data[1]:
                    self.box.insert("end",data[1]+"\n")
                    self.box.see("end")
        self.after(80,self.poll)

    def close(self):
        if self.stop:
            self.stop.set()
        self.destroy()
